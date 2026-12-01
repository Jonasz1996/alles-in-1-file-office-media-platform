package org.platform.app.media

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Person
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.MediaProfile
import org.platform.app.api.MediaProfiles
import org.platform.app.api.ProfileIn
import org.platform.app.api.ProfilePatch
import org.platform.app.api.SelectIn
import org.platform.app.api.SelectOut

/** De grenzen van de kijkwijzer, zoals op de website; null = geen grens. */
private val AGES = listOf<Int?>(null, 0, 6, 9, 12, 14, 16)

@Composable
private fun ageLabel(age: Int?): String = when (age) {
    null -> stringResource(R.string.profiles_no_limit)
    0 -> stringResource(R.string.profiles_age_all)
    else -> stringResource(R.string.profiles_age, age)
}

/**
 * "Wie kijkt er?": het profiel van dit toestel kiezen (met de pincode als het profiel er een
 * heeft). Het token gaat mee met elk verzoek naar /api/v1/media (X-Media-Profile); de server
 * past het kinderslot en de eigen voortgang van het profiel toe.
 *
 * 0.2: met meer dan één profiel vraagt de app het bij elke start van de app (zoals de website op
 * de mediastart), en vanuit een profiel zonder kinderslot kun je profielen maken, aanpassen
 * (naam, leeftijd, pincode) en weggooien.
 */
@Composable
fun ProfileButton(app: PlatformApp, onSwitched: () -> Unit) {
    var data by remember { mutableStateOf<MediaProfiles?>(null) }
    var open by remember { mutableStateOf(false) }
    var tick by remember { mutableStateOf(0) }
    LaunchedEffect(tick) {
        data = runCatching { app.api.get("/api/v1/media/profiles", MediaProfiles.serializer()) }.getOrNull()
        val d = data
        if (d != null && d.profiles.size > 1 && !app.profileAsked) {
            app.profileAsked = true
            open = true
        }
    }
    val d = data ?: return
    val current = d.profiles.firstOrNull { it.id == d.current }
    TextButton(onClick = { open = true }) {
        Icon(Icons.Filled.Person, contentDescription = null)
        Text(current?.name ?: stringResource(R.string.profiles_title))
    }
    if (open) {
        ProfilesDialog(
            app, d,
            onClose = { open = false },
            onChanged = { tick++ },
        ) {
            open = false
            tick++
            onSwitched()
        }
    }
}

@Composable
private fun ProfilesDialog(
    app: PlatformApp,
    data: MediaProfiles,
    onClose: () -> Unit,
    onChanged: () -> Unit,
    onSwitched: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var pinFor by remember { mutableStateOf<MediaProfile?>(null) }
    var pin by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    // Bewerken: null = niet; een profiel; of "nieuw" (id leeg)
    var editing by remember { mutableStateOf<MediaProfile?>(null) }

    fun choose(p: MediaProfile, code: String?) {
        scope.launch {
            try {
                val out = app.api.send("POST", "/api/v1/media/profiles/${p.id}/select", SelectIn.serializer(), SelectIn(code), SelectOut.serializer())!!
                app.session.mediaProfile = out.token
                onSwitched()
            } catch (e: Exception) {
                error = e.message ?: e.toString()
            }
        }
    }

    editing?.let { p ->
        ProfileEditor(app, p.takeIf { it.id.isNotEmpty() }, onDone = { changed ->
            editing = null
            if (changed) onChanged()
        })
        return
    }

    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.profiles_title)) },
        text = {
            Column {
                val who = pinFor
                if (who == null) {
                    LazyColumn(Modifier.heightIn(max = 400.dp)) {
                        items(data.profiles, key = { it.id }) { p ->
                            ListItem(
                                headlineContent = { Text(p.name + if (p.id == data.current) " ✓" else "") },
                                supportingContent = {
                                    val bits = listOfNotNull(
                                        p.max_age?.let { ageLabel(it) },
                                        if (p.has_pin) stringResource(R.string.profiles_locked) else null,
                                    )
                                    if (bits.isNotEmpty()) Text(bits.joinToString(" · "))
                                },
                                trailingContent = {
                                    if (data.can_manage) {
                                        IconButton(onClick = { editing = p }) {
                                            Icon(Icons.Filled.Edit, contentDescription = stringResource(R.string.profiles_edit))
                                        }
                                    }
                                },
                                modifier = Modifier.clickable {
                                    when {
                                        p.id == data.current -> onClose()
                                        p.has_pin -> { pinFor = p; pin = ""; error = null }
                                        else -> choose(p, null)
                                    }
                                },
                            )
                        }
                    }
                } else {
                    Text(stringResource(R.string.profiles_pin_for, who.name))
                    OutlinedTextField(
                        value = pin,
                        onValueChange = { pin = it.filter(Char::isDigit).take(8) },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            val p = pinFor
            if (p != null) {
                TextButton(onClick = { choose(p, pin) }) { Text(stringResource(R.string.profiles_choose)) }
            } else if (data.can_manage) {
                TextButton(onClick = { editing = MediaProfile(id = "", name = "") }) { Text(stringResource(R.string.profiles_new)) }
            }
        },
        dismissButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.cancel)) } },
    )
}

/** Een profiel maken (profile null) of aanpassen: naam, leeftijdsgrens, pincode; weggooien. */
@Composable
private fun ProfileEditor(app: PlatformApp, profile: MediaProfile?, onDone: (Boolean) -> Unit) {
    val scope = rememberCoroutineScope()
    val self = profile?.id == "self"
    var name by remember { mutableStateOf(profile?.name.orEmpty()) }
    var age by remember { mutableStateOf(profile?.max_age) }
    var pin by remember { mutableStateOf("") }
    var clearPin by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val badPin = pin.isNotEmpty() && pin.length !in 4..8

    fun save() {
        busy = true
        scope.launch {
            try {
                if (profile == null) {
                    app.api.send(
                        "POST", "/api/v1/media/profiles", ProfileIn.serializer(),
                        ProfileIn(name.trim(), age, pin.ifEmpty { null }), MediaProfile.serializer(),
                    )
                } else {
                    app.api.send(
                        "PATCH", "/api/v1/media/profiles/${profile.id}", ProfilePatch.serializer(),
                        ProfilePatch(
                            name = name.trim().takeIf { !self && it != profile.name },
                            max_age = age,
                            clear_age = age == null && profile.max_age != null,
                            pin = pin.ifEmpty { null },
                            clear_pin = clearPin && pin.isEmpty(),
                        ),
                        MediaProfile.serializer(),
                    )
                }
                onDone(true)
            } catch (e: Exception) {
                error = e.message ?: e.toString()
            } finally {
                busy = false
            }
        }
    }

    fun remove() {
        val p = profile ?: return
        busy = true
        scope.launch {
            try {
                app.api.call("DELETE", "/api/v1/media/profiles/${p.id}").close()
                onDone(true)
            } catch (e: Exception) {
                error = e.message ?: e.toString()
            } finally {
                busy = false
            }
        }
    }

    AlertDialog(
        onDismissRequest = { onDone(false) },
        title = { Text(stringResource(if (profile == null) R.string.profiles_new else R.string.profiles_edit)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it.take(40) },
                    enabled = !self,
                    singleLine = true,
                    label = { Text(stringResource(R.string.profiles_name)) },
                    modifier = Modifier.fillMaxWidth(),
                )
                Text(stringResource(R.string.profiles_age_title), style = MaterialTheme.typography.labelLarge)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(AGES) { a ->
                        FilterChip(selected = age == a, onClick = { age = a }, label = { Text(ageLabel(a)) })
                    }
                }
                OutlinedTextField(
                    value = pin,
                    onValueChange = { pin = it.filter(Char::isDigit).take(8) },
                    singleLine = true,
                    isError = badPin,
                    label = { Text(stringResource(R.string.profiles_pin_new)) },
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth(),
                )
                if (profile?.has_pin == true) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = clearPin, onCheckedChange = { clearPin = it })
                        Text(stringResource(R.string.profiles_pin_clear))
                    }
                }
                if (profile != null && !self) {
                    TextButton(onClick = { remove() }, enabled = !busy) {
                        Text(stringResource(R.string.profiles_delete), color = MaterialTheme.colorScheme.error)
                    }
                }
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            TextButton(onClick = { save() }, enabled = !busy && !badPin && (self || name.isNotBlank())) {
                Text(stringResource(R.string.save))
            }
        },
        dismissButton = { TextButton(onClick = { onDone(false) }) { Text(stringResource(R.string.cancel)) } },
    )
}
