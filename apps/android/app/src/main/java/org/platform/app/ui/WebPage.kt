package org.platform.app.ui

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.view.ViewGroup
import android.webkit.PermissionRequest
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
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp

/**
 * Een pagina van de web-app in de app (0.7.0), zonder opnieuw in te loggen: dezelfde token-brug
 * als Gesprekken (ui/Chat.kt), alleen voor de origin van het platform. Voor de assistent vanuit de
 * auto-launcher (`/?assistent=1`) en Jarvis (0.8.0, `/jarvis`).
 *
 * `mic`: de pagina mag de microfoon vragen (Jarvis): alleen voor de eigen origin en alleen de
 * microfoon (geen camera), met de gewone vraag van Android als de app die toestemming nog niet
 * had. Geluid mag dan ook zonder tik spelen (Jarvis leest voor).
 */
@SuppressLint("SetJavaScriptEnabled", "RequiresFeature")
@Composable
fun WebPage(app: PlatformApp, path: String, mic: Boolean = false, onBack: () -> Unit) {
    val context = LocalContext.current
    val activity = context as Activity
    val scope = remember { MainScope() }
    val pending = remember { arrayOfNulls<PermissionRequest>(1) }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val request = pending[0] ?: return@rememberLauncherForActivityResult
        pending[0] = null
        if (granted) request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) else request.deny()
    }
    val web = remember(path) {
        val server = app.session.server!!.trimEnd('/')
        val origin = ChatWeb.origin(server)
        WebView(activity).apply {
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            if (mic) {
                settings.mediaPlaybackRequiresUserGesture = false
                webChromeClient = object : WebChromeClient() {
                    override fun onPermissionRequest(request: PermissionRequest) {
                        activity.runOnUiThread {
                            val audioOnly = request.resources.all { it == PermissionRequest.RESOURCE_AUDIO_CAPTURE }
                            if (ChatWeb.origin(request.origin.toString()) != origin || !audioOnly) {
                                request.deny()
                                return@runOnUiThread
                            }
                            val granted = ContextCompat.checkSelfPermission(activity, Manifest.permission.RECORD_AUDIO) ==
                                PackageManager.PERMISSION_GRANTED
                            if (granted) {
                                request.grant(request.resources)
                            } else {
                                pending[0]?.deny()
                                pending[0] = request
                                askMic.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        }
                    }
                }
            }
            if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                WebViewCompat.addWebMessageListener(this, "PlatformApp", setOf(origin)) { _, message, source, isMainFrame, reply ->
                    if (!isMainFrame || source.toString().trimEnd('/') != origin) return@addWebMessageListener
                    if (message.data == "token") scope.launch { reply.postMessage(app.api.freshToken().orEmpty()) }
                }
            }
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    if (ChatWeb.origin(request.url.toString()) == origin) return false
                    runCatching { activity.startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                    return true
                }
            }
            loadUrl(server + path)
        }
    }
    DisposableEffect(web) {
        onDispose {
            scope.cancel()
            (web.parent as? ViewGroup)?.removeView(web)
            web.destroy()
        }
    }
    BackHandler { if (web.canGoBack()) web.goBack() else onBack() }
    AndroidView(factory = { web }, modifier = Modifier.fillMaxSize())
}
