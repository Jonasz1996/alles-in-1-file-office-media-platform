package org.platform.app.ui

import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Environment
import android.os.Handler
import android.os.Looper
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
import java.io.FileInputStream
import java.io.InputStream
import java.security.MessageDigest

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

/** De sha256 van een stroom, als hex (klein). */
fun sha256(input: InputStream): String {
    val digest = MessageDigest.getInstance("SHA-256")
    val buf = ByteArray(1 shl 16)
    while (true) {
        val n = input.read(buf)
        if (n < 0) break
        digest.update(buf, 0, n)
    }
    return digest.digest().joinToString("") { "%02x".format(it) }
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
        // De sha256 van de APK (0.2.4); een ouder platform heeft die route niet: dan geen controle
        val want = runCatching {
            app.api.get("/api/v1/apps/sha256", MapSerializer(String.serializer(), String.serializer()))["android"]
        }.getOrNull()
        val request = DownloadManager.Request(Uri.parse(app.api.url("/api/v1/apps/file/platform-android.apk")))
            .addRequestHeader("Authorization", "Bearer $token")
            .setTitle("Platform $version")
            .setMimeType("application/vnd.android.package-archive")
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "platform-android-$version.apk")
        val id = (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
        context.getSharedPreferences("update", Context.MODE_PRIVATE).edit()
            .putLong("download_id", id)
            .putString("download_sha", want)
            .apply()
        Toast.makeText(context, context.getString(R.string.update_started), Toast.LENGTH_LONG).show()
    } catch (e: Exception) {
        Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
    }
}

/**
 * Na de download van een update (0.2.4): de sha256 van de APK nakijken tegen die van het
 * platform. Klopt ze niet (halve of beschadigde download), dan gaat het bestand weg (ook de
 * melding die het installeren opent) en zegt de app het.
 */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != DownloadManager.ACTION_DOWNLOAD_COMPLETE) return
        val id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1)
        val prefs = context.getSharedPreferences("update", Context.MODE_PRIVATE)
        if (id < 0 || id != prefs.getLong("download_id", -2)) return
        val want = prefs.getString("download_sha", null)
        prefs.edit().remove("download_id").remove("download_sha").apply()
        if (want.isNullOrBlank()) return
        val app = context.applicationContext
        val pending = goAsync()
        Thread {
            try {
                val dm = app.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
                val got = runCatching {
                    dm.openDownloadedFile(id).use { pfd -> FileInputStream(pfd.fileDescriptor).use { sha256(it) } }
                }.getOrNull() ?: return@Thread // mislukte download: dat meldt DownloadManager zelf
                if (!got.equals(want.trim(), ignoreCase = true)) {
                    dm.remove(id)
                    Handler(Looper.getMainLooper()).post {
                        Toast.makeText(app, app.getString(R.string.update_bad_sum), Toast.LENGTH_LONG).show()
                    }
                }
            } finally {
                pending.finish()
            }
        }.start()
    }
}
