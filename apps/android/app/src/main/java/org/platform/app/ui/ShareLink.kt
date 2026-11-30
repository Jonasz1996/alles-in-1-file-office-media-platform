package org.platform.app.ui

import android.content.Context
import android.content.Intent
import kotlinx.serialization.builtins.ListSerializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.FileNode
import org.platform.app.api.NewLink
import org.platform.app.api.ShareOut

/**
 * Een link die de app opnieuw mag geven (puur, getest in PureTest): een publieke link om te
 * bekijken, zonder wachtwoord en zonder vervaldatum. Zo maakt elke tik op *Link delen* niet
 * telkens een nieuwe link; een link met wachtwoord of einddatum laat de app met rust.
 */
fun reusableLink(shares: List<ShareOut>): String? =
    shares.firstOrNull {
        it.type == "link" && it.permission == "read" && it.expires_at == null && it.link?.has_password == false
    }?.link?.url

/** Het volledige adres van een link om te bekijken voor dit bestand of deze map (alleen de eigenaar). */
suspend fun shareLink(app: PlatformApp, node: FileNode): String {
    val shares = app.api.get("/api/v1/files/${node.id}/shares", ListSerializer(ShareOut.serializer()))
    val path = reusableLink(shares)
        ?: app.api.send(
            "POST", "/api/v1/files/${node.id}/links",
            NewLink.serializer(), NewLink(label = "Android"), ShareOut.serializer(),
        )!!.link!!.url
    return app.api.url(path)
}

/** Het deelvenster van Android met de link (WhatsApp, mail, kopiëren). */
fun shareText(context: Context, name: String, url: String) {
    val send = Intent(Intent.ACTION_SEND)
        .setType("text/plain")
        .putExtra(Intent.EXTRA_SUBJECT, name)
        .putExtra(Intent.EXTRA_TEXT, url)
    context.startActivity(Intent.createChooser(send, context.getString(R.string.files_share)))
}
