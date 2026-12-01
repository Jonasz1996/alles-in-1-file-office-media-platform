package org.platform.app.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import org.platform.app.R
import java.io.IOException
import java.util.concurrent.atomic.AtomicLong

/** Een upload die nu loopt (0.2.40): naam, hoeveel al weg is, en stoppen. */
class Upload(val id: Long, val name: String, val total: Long) {
    val done = mutableLongStateOf(0L)

    @Volatile
    var stopped = false
        private set

    fun stop() {
        stopped = true
    }
}

/** Gestopt door wie de upload stopte (geen fout om te melden). */
class UploadStopped : IOException("Gestopt")

/**
 * Wat er nu naar het platform gaat (0.2.40): uploaden in Bestanden, delen vanuit een andere app en
 * de synchronisatie. upload() in FilesScreen.kt meldt zich hier aan en af.
 */
object Uploads {
    private val ids = AtomicLong()
    val active = mutableStateListOf<Upload>()

    /** Telt op na elke rij van UploadService (0.2.48): Bestanden laadt dan opnieuw. */
    val finished = androidx.compose.runtime.mutableIntStateOf(0)

    fun start(name: String, total: Long): Upload = Upload(ids.incrementAndGet(), name, total).also { u ->
        android.os.Handler(android.os.Looper.getMainLooper()).post { active.add(u) }
    }

    fun end(u: Upload) {
        android.os.Handler(android.os.Looper.getMainLooper()).post { active.remove(u) }
    }
}

/** Het deel dat klaar is, tussen 0 en 1 (puur, getest in PureTest); onbekende grootte: 0. */
fun uploadFraction(done: Long, total: Long): Float = if (total <= 0) 0f else (done.toFloat() / total).coerceIn(0f, 1f)

/** De lijst bovenaan Bestanden zolang er iets loopt. */
@Composable
fun UploadList() {
    if (Uploads.active.isEmpty()) return
    Column(Modifier.fillMaxWidth()) {
        Uploads.active.toList().forEach { u ->
            val done = u.done.longValue
            ListItem(
                headlineContent = { Text(u.name, maxLines = 1) },
                supportingContent = {
                    Column {
                        Text(
                            if (u.total > 0) stringResource(R.string.upload_busy, (uploadFraction(done, u.total) * 100).toInt(), size(u.total))
                            else stringResource(R.string.upload_busy_unknown, size(done)),
                        )
                        LinearProgressIndicator(progress = { uploadFraction(done, u.total) }, modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
                    }
                },
                trailingContent = {
                    IconButton(onClick = { u.stop() }) {
                        Icon(Icons.Filled.Close, contentDescription = stringResource(R.string.upload_stop))
                    }
                },
            )
        }
    }
}
