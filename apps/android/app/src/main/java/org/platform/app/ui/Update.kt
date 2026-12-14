package org.platform.app.ui

import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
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
import java.io.File
import java.io.FileInputStream
import java.io.InputStream
import java.io.OutputStream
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

/**
 * Is de versie op het platform een update voor deze app? Sinds 14/12 heeft het label de
 * versionCode erachter ("0.8.0+69"): dan telt alleen die, en een lagere of gelijke code is nooit
 * een update (Android weigert een lagere code toch). Zonder code (ouder platform of label): de
 * versie zoals vroeger.
 */
fun isUpdate(latest: String, currentName: String, currentCode: Long): Boolean {
    val code = latest.substringAfter('+', "").toLongOrNull()
    return if (code != null) code > currentCode else newer(latest, currentName)
}

/**
 * Het updatekanaal van dit toestel (14/12): "stabiel" (standaard; tags clients-v* op GitHub) of
 * "test" (elke build van de hoofdlijn). Het platform geeft voor stabiel de testbuild zolang er nog
 * geen stabiele is. Terug naar stabiel zet niets terug: een lagere versie is nooit een update.
 */
object UpdateChannel {
    const val STABLE = "stabiel"
    const val TEST = "test"

    fun get(context: Context): String =
        context.getSharedPreferences("update", Context.MODE_PRIVATE).getString("kanaal", STABLE) ?: STABLE

    fun set(context: Context, channel: String) {
        context.getSharedPreferences("update", Context.MODE_PRIVATE).edit()
            .putString("kanaal", if (channel == TEST) TEST else STABLE)
            .remove("asked") // in het nieuwe kanaal opnieuw vragen
            .apply()
    }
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
            val kanaal = UpdateChannel.get(context)
            app.api.get("/api/v1/apps/versions?kanaal=$kanaal", MapSerializer(String.serializer(), String.serializer()))
        }.getOrNull() ?: return@LaunchedEffect
        val v = versions["android"] ?: return@LaunchedEffect
        val update = isUpdate(v, BuildConfig.VERSION_NAME, BuildConfig.VERSION_CODE.toLong())
        if (update && prefs.getString("asked", null) != v) latest = v
    }
    val v = latest ?: return
    AlertDialog(
        onDismissRequest = { prefs.edit().putString("asked", v).apply(); latest = null },
        title = { Text(stringResource(R.string.update_title)) },
        text = { Text(stringResource(R.string.update_text, v.substringBefore('+'), BuildConfig.VERSION_NAME)) },
        confirmButton = {
            TextButton(onClick = {
                prefs.edit().putString("asked", v).apply()
                latest = null
                scope.launch { download(app, context, v.substringBefore('+')) }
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
        val kanaal = UpdateChannel.get(context)
        val want = runCatching {
            app.api.get("/api/v1/apps/sha256?kanaal=$kanaal", MapSerializer(String.serializer(), String.serializer()))["android"]
        }.getOrNull()
        val request = DownloadManager.Request(Uri.parse(app.api.url("/api/v1/apps/file/platform-android.apk?kanaal=$kanaal")))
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
 * melding die het installeren opent) en zegt de app het. Sinds 14/12 ook: is de APK geen nieuwere
 * versionCode dan deze app (een oudere build op het platform), dan gaat hij ook weg, in plaats van
 * dat Android later zegt dat installeren niet lukt.
 */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != DownloadManager.ACTION_DOWNLOAD_COMPLETE) return
        val id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1)
        val prefs = context.getSharedPreferences("update", Context.MODE_PRIVATE)
        if (id < 0 || id != prefs.getLong("download_id", -2)) return
        val want = prefs.getString("download_sha", null)
        prefs.edit().remove("download_id").remove("download_sha").apply()
        val app = context.applicationContext
        val pending = goAsync()
        Thread {
            val copy = File(app.cacheDir, "update-check.apk")
            try {
                val dm = app.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
                // Eén keer lezen: de sha256 en een kopie voor PackageManager (die wil een pad)
                val got = runCatching {
                    dm.openDownloadedFile(id).use { pfd ->
                        FileInputStream(pfd.fileDescriptor).use { input ->
                            copy.outputStream().use { out -> sha256(TeeInputStream(input, out)) }
                        }
                    }
                }.getOrNull() ?: return@Thread // mislukte download: dat meldt DownloadManager zelf
                val message = when {
                    !want.isNullOrBlank() && !got.equals(want.trim(), ignoreCase = true) -> R.string.update_bad_sum
                    !isNewerApk(app, copy) -> R.string.update_older
                    else -> null
                }
                if (message != null) {
                    dm.remove(id)
                    Handler(Looper.getMainLooper()).post {
                        Toast.makeText(app, app.getString(message), Toast.LENGTH_LONG).show()
                    }
                }
            } finally {
                copy.delete()
                pending.finish()
            }
        }.start()
    }
}

/** Heeft de APK een hogere versionCode dan de geïnstalleerde app? Onleesbaar: ja (dan beslist Android). */
@Suppress("DEPRECATION")
private fun isNewerApk(context: Context, apk: File): Boolean {
    val info = context.packageManager.getPackageArchiveInfo(apk.path, 0) ?: return true
    if (info.packageName != context.packageName) return false
    val code = if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()
    return code > BuildConfig.VERSION_CODE.toLong()
}

/** Schrijft alles wat gelezen wordt ook naar `out`. */
private class TeeInputStream(private val input: InputStream, private val out: OutputStream) : InputStream() {
    override fun read(): Int = input.read().also { if (it >= 0) out.write(it) }
    override fun read(b: ByteArray, off: Int, len: Int): Int =
        input.read(b, off, len).also { if (it > 0) out.write(b, off, it) }
}
