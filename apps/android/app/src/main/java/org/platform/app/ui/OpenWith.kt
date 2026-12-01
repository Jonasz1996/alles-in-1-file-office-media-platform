package org.platform.app.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.webkit.MimeTypeMap
import android.widget.Toast
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.FileNode
import java.io.File

/** Groter dan dit gaat naar Downloads in plaats van de cache (0.2.55). */
const val OPEN_WITH_MAX = 500L * 1024 * 1024

/** Een naam die veilig in een map kan (puur, getest in PureTest): geen / \ : en geen lege naam. */
fun safeFileName(name: String): String =
    name.replace(Regex("[/\\\\:*?\"<>|\\u0000-\\u001f]"), "_").trim().trimStart('.').ifEmpty { "bestand" }.take(120)

/**
 * Openen met een andere app (0.2.55): een bestand dat de app zelf niet toont (docx, zip, …) gaat
 * naar de cache en het keuzevenster van Android opent het (via de FileProvider, alleen lezen).
 * Geen app die het kan, of te groot: dan naar Downloads zoals voorheen.
 */
suspend fun openWith(app: PlatformApp, context: Context, node: FileNode) {
    if (node.size > OPEN_WITH_MAX) return download(app, context, node)
    try {
        val dir = File(context.cacheDir, "openen")
        val file = withContext(Dispatchers.IO) {
            dir.deleteRecursively() // alleen het laatste bestand bewaren
            val sub = File(dir, node.id.filter { it.isLetterOrDigit() || it == '-' }).apply { mkdirs() }
            File(sub, safeFileName(node.name))
        }
        fetch(app, node.id, file)
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
        val type = node.mime
            ?: MimeTypeMap.getSingleton().getMimeTypeFromExtension(node.name.substringAfterLast('.', "").lowercase())
            ?: "application/octet-stream"
        val view = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, type)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        try {
            context.startActivity(Intent.createChooser(view, context.getString(R.string.open_with)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(context, context.getString(R.string.open_with_none), Toast.LENGTH_LONG).show()
            download(app, context, node)
        }
    } catch (e: Exception) {
        Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
    }
}
