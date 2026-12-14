package org.platform.app.media

import org.platform.app.api.PlayOut

// Afspeeldiagnose (i-knop, 0.8.4; zoals de web-speler, web/src/player/diag.ts): wat de server
// besliste (mode, redenen, de bron) en wat ExoPlayer ervan maakt (decoders, beeld, verloren
// frames, fout). Puur, getest in PureTest; de regels zijn ook als tekst te kopiëren. Geen sid of
// adres (daar zit de sleutel van de sessie in).

/** Wat ExoPlayer tijdens het afspelen meldt (AnalyticsListener) en de formaten van nu. */
data class ExoDiag(
    val videoMime: String? = null,
    val videoCodecs: String? = null,
    val width: Int = 0,
    val height: Int = 0,
    val bitrate: Int = 0,
    val audioMime: String? = null,
    val audioChannels: Int = 0,
    val videoDecoder: String? = null,
    val audioDecoder: String? = null,
    val dropped: Int = 0,
    val error: String? = null,
    val ttffMs: Long? = null,
)

/** De sleutels (in deze volgorde in het venster); de app geeft elk een tekst (diag_<sleutel>). */
enum class DiagKey { ENGINE, MODE, REASONS, CONTAINER, VIDEO, AUDIO, MIME, DECODER_VIDEO, DECODER_AUDIO, PICTURE, DROPPED, ERROR, TTFF, DEVICE }

fun playDiagRows(out: PlayOut?, casting: Boolean, exo: ExoDiag, device: String): List<Pair<DiagKey, String>> {
    val rows = mutableListOf<Pair<DiagKey, String>>()
    rows += DiagKey.ENGINE to if (casting) "Chromecast" else "ExoPlayer"
    rows += DiagKey.MODE to (out?.mode ?: "-")
    rows += DiagKey.REASONS to (out?.reasons?.takeIf { it.isNotEmpty() }?.joinToString(", ") ?: "-")
    val src = out?.source
    rows += DiagKey.CONTAINER to (src?.container ?: "-")
    rows += DiagKey.VIDEO to (src?.video ?: "-")
    val ch = src?.audio_channels
    rows += DiagKey.AUDIO to (src?.audio?.let { a -> if (ch != null && ch > 0) "$a ($ch kan.)" else a } ?: "-")
    rows += DiagKey.MIME to (out?.mime?.ifBlank { null } ?: "-")
    if (!casting) {
        val vFormat = listOfNotNull(exo.videoMime, exo.videoCodecs).joinToString(" ")
        rows += DiagKey.DECODER_VIDEO to (listOfNotNull(exo.videoDecoder, vFormat.ifBlank { null }?.let { "($it)" }).joinToString(" ").ifBlank { "-" })
        val aFormat = listOfNotNull(exo.audioMime, exo.audioChannels.takeIf { it > 0 }?.let { "$it kan." }).joinToString(", ")
        rows += DiagKey.DECODER_AUDIO to (listOfNotNull(exo.audioDecoder, aFormat.ifBlank { null }?.let { "($it)" }).joinToString(" ").ifBlank { "-" })
        if (exo.height > 0) {
            val rate = if (exo.bitrate > 0) " · %.1f Mbit/s".format(java.util.Locale.ROOT, exo.bitrate / 1_000_000.0) else ""
            rows += DiagKey.PICTURE to "${exo.width}×${exo.height}$rate"
        }
        rows += DiagKey.DROPPED to exo.dropped.toString()
    }
    rows += DiagKey.ERROR to (exo.error ?: "-")
    exo.ttffMs?.let { rows += DiagKey.TTFF to "%.1f s".format(java.util.Locale.ROOT, it / 1000.0) }
    rows += DiagKey.DEVICE to device.take(200)
    return rows
}

/** De regels als tekst om te kopiëren; label: de tekst van een sleutel in de taal van de app. */
fun playDiagText(rows: List<Pair<DiagKey, String>>, label: (DiagKey) -> String): String =
    rows.joinToString("\n") { (k, v) -> "${label(k)}: $v" }
