package org.platform.app.ui

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.view.ViewGroup
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp

/**
 * Gesprekken (0.3.0, plugin gesprekken van het platform): chatten en bellen zoals WhatsApp. De
 * pagina /gesprekken van de web-app in een WebView, zodat het bellen (WebRTC) hetzelfde is als in
 * de browser. Inloggen hoeft niet opnieuw: de pagina vraagt het access-token van de app via een
 * brug die ALLEEN de pagina's van het eigen platform zien (addWebMessageListener met de origin van
 * het platform, alleen het hoofdframe; geen addJavascriptInterface, dat elk frame zou zien).
 *
 * De WebView blijft bestaan als je naar een ander tabblad gaat: een oproep loopt door. Komt er een
 * oproep binnen terwijl je elders in de app bent, dan meldt de pagina "ring" en springt de app naar
 * dit tabblad. Is de app dicht, dan komt de pushmelding via ntfy (plugin ntfy).
 */
object ChatWeb {
    @SuppressLint("StaticFieldLeak") // dezelfde activity (singleTask, configChanges); zie get()
    private var view: WebView? = null
    private var owner: Activity? = null

    /** Wat de app doet als de pagina "ring" meldt (naar het tabblad Gesprekken). */
    var onRing: (() -> Unit)? = null

    // De vraag om camera/microfoon en de bestandskiezer wachten hier op het antwoord van Android
    var pendingPermission: PermissionRequest? = null
    var pendingFiles: ValueCallback<Array<Uri>>? = null
    var askPermissions: ((Array<String>) -> Unit)? = null
    var pickFiles: ((Intent) -> Unit)? = null

    /** Het adres van het platform als origin ("https://media.example.be", met poort als die er is). */
    fun origin(server: String): String {
        val uri = Uri.parse(server.trimEnd('/'))
        val port = if (uri.port > 0) ":${uri.port}" else ""
        return "${uri.scheme}://${uri.host}$port"
    }

    fun get(activity: Activity, app: PlatformApp): WebView {
        view?.let { if (owner === activity) return it }
        view?.destroy()
        val server = app.session.server!!.trimEnd('/')
        val web = WebView(activity)
        setup(web, activity, app, server)
        web.loadUrl("$server/gesprekken")
        view = web
        owner = activity
        return web
    }

    /** Bij uitloggen: alles weg (de pagina hield het token van dit account). */
    fun reset() {
        view?.destroy()
        view = null
        owner = null
    }

    @SuppressLint("SetJavaScriptEnabled", "RequiresFeature")
    private fun setup(web: WebView, activity: Activity, app: PlatformApp, server: String) {
        val origin = origin(server)
        val scope: CoroutineScope = MainScope()
        web.layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false

        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            WebViewCompat.addWebMessageListener(web, "PlatformApp", setOf(origin)) { _, message, source, isMainFrame, reply ->
                if (!isMainFrame || source.toString().trimEnd('/') != origin) return@addWebMessageListener
                when (message.data) {
                    "token" -> scope.launch { reply.postMessage(app.api.freshToken().orEmpty()) }
                    "ring" -> onRing?.invoke()
                }
            }
        }

        web.webViewClient = object : WebViewClient() {
            // Alleen het eigen platform in de app; een andere link opent de browser
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (origin(url.toString()) == origin) return false
                runCatching { activity.startActivity(Intent(Intent.ACTION_VIEW, url)) }
                return true
            }
        }

        web.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                activity.runOnUiThread {
                    if (origin(request.origin.toString()) != origin) {
                        request.deny()
                        return@runOnUiThread
                    }
                    val needed = mutableListOf<String>()
                    if (PermissionRequest.RESOURCE_AUDIO_CAPTURE in request.resources) needed += Manifest.permission.RECORD_AUDIO
                    if (PermissionRequest.RESOURCE_VIDEO_CAPTURE in request.resources) needed += Manifest.permission.CAMERA
                    val missing = needed.filter {
                        ContextCompat.checkSelfPermission(activity, it) != PackageManager.PERMISSION_GRANTED
                    }
                    if (missing.isEmpty()) {
                        request.grant(request.resources)
                    } else {
                        pendingPermission?.deny()
                        pendingPermission = request
                        askPermissions?.invoke(missing.toTypedArray()) ?: request.deny()
                    }
                }
            }

            override fun onShowFileChooser(
                webView: WebView,
                callback: ValueCallback<Array<Uri>>,
                params: FileChooserParams,
            ): Boolean {
                pendingFiles?.onReceiveValue(emptyArray())
                pendingFiles = callback
                val pick = pickFiles
                if (pick == null) {
                    pendingFiles = null
                    return false
                }
                pick(params.createIntent().putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE))
                return true
            }
        }

        // Downloaden: de link (met een kortlevend token) in de browser openen
        web.setDownloadListener { url, _, _, _, _ ->
            runCatching { activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
        }
    }
}

@Composable
fun ChatScreen(app: PlatformApp, onBack: () -> Unit) {
    val context = LocalContext.current
    val activity = context as Activity
    val web = remember(activity) { ChatWeb.get(activity, app) }

    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        val request = ChatWeb.pendingPermission ?: return@rememberLauncherForActivityResult
        ChatWeb.pendingPermission = null
        if (result.values.all { it }) request.grant(request.resources) else request.deny()
    }
    val files = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val callback = ChatWeb.pendingFiles ?: return@rememberLauncherForActivityResult
        ChatWeb.pendingFiles = null
        callback.onReceiveValue(
            WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data) ?: emptyArray(),
        )
    }

    DisposableEffect(web) {
        ChatWeb.askPermissions = { permissions.launch(it) }
        ChatWeb.pickFiles = { files.launch(it) }
        // Uit de vorige ouder halen (bij terugkomen op het tabblad)
        (web.parent as? ViewGroup)?.removeView(web)
        onDispose {
            ChatWeb.askPermissions = null
            ChatWeb.pickFiles = null
            (web.parent as? ViewGroup)?.removeView(web)
        }
    }

    // Terug: eerst binnen de pagina terug (van een gesprek naar de lijst), dan uit het tabblad
    BackHandler { if (web.canGoBack()) web.goBack() else onBack() }

    AndroidView(factory = { web }, modifier = Modifier.fillMaxSize())
}
