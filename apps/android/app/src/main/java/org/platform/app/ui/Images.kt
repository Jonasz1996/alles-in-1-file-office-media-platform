package org.platform.app.ui

import android.content.Context
import coil.ImageLoader
import coil.disk.DiskCache
import coil.memory.MemoryCache
import coil.request.ImageRequest
import okhttp3.OkHttpClient

/**
 * Posters en hoesjes (0.2.11). Het platform geeft ondertekende adressen: `exp` en `sig` in het
 * adres veranderen om de paar uur, terwijl het plaatje zelf hetzelfde blijft (de sha256 staat in
 * het pad). Coil gebruikte het volle adres als sleutel en haalde zo hetzelfde plaatje telkens
 * opnieuw. Nu is de sleutel het adres zonder `exp` en `sig` ([imageKey]), en staat er een vaste
 * schijfcache van 250 MB naast de app.
 */
fun imageKey(url: String): String {
    val q = url.indexOf('?')
    if (q < 0) return url
    val keep = url.substring(q + 1).split('&').filter { p ->
        val name = p.substringBefore('=')
        p.isNotEmpty() && name != "exp" && name != "sig"
    }
    return if (keep.isEmpty()) url.substring(0, q) else url.substring(0, q) + "?" + keep.joinToString("&")
}

/** Een verzoek voor een plaatje van het platform, met de vaste sleutel voor geheugen en schijf. */
fun imageRequest(context: Context, url: String): ImageRequest {
    val key = imageKey(url)
    return ImageRequest.Builder(context)
        .data(url)
        .memoryCacheKey(key)
        .diskCacheKey(key)
        .crossfade(true)
        .build()
}

/** De ImageLoader van de app (PlatformApp is de ImageLoaderFactory). */
fun platformImageLoader(context: Context, http: OkHttpClient): ImageLoader =
    ImageLoader.Builder(context)
        .okHttpClient(http)
        .memoryCache { MemoryCache.Builder(context).maxSizePercent(0.20).build() }
        .diskCache {
            DiskCache.Builder()
                .directory(context.cacheDir.resolve("beelden"))
                .maxSizeBytes(250L * 1024 * 1024)
                .build()
        }
        // De inhoud hoort bij de sha256 in het pad en verandert dus niet: niet opnieuw vragen
        // omdat max-age voorbij is (een nieuw adres geeft toch hetzelfde plaatje)
        .respectCacheHeaders(false)
        .build()
