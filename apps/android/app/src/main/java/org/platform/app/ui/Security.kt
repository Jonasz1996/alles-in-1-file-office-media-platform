package org.platform.app.ui

import java.net.URI

/**
 * Gaat een wachtwoord onversleuteld over het internet? (0.2.7) Waar: een http-adres naar een
 * publiek adres. Niet: https, of http binnen het eigen netwerk (192.168.x.x, 10.x, 172.16–31.x,
 * 100.64–127.x van een VPN, localhost, een naam zonder punt of op .local/.lan/.home.arpa/.internal).
 */
fun insecureServer(url: String): Boolean {
    val uri = runCatching { URI(url.trim()) }.getOrNull() ?: return false
    if (!uri.scheme.equals("http", ignoreCase = true)) return false
    val host = uri.host?.lowercase()?.trim('[', ']') ?: return false
    return !localHost(host)
}

private fun localHost(host: String): Boolean {
    if (host == "localhost" || !host.contains('.') && !host.contains(':')) return true
    if (listOf(".local", ".lan", ".home.arpa", ".internal", ".localhost").any { host.endsWith(it) }) return true
    if (host.contains(':')) {
        // IPv6: ::1, fe80::/10 (link-local), fc00::/7 (uniek lokaal)
        return host == "::1" || host.startsWith("fe8") || host.startsWith("fe9") ||
            host.startsWith("fea") || host.startsWith("feb") || host.startsWith("fc") || host.startsWith("fd")
    }
    val parts = host.split('.').map { it.toIntOrNull() ?: return false }
    if (parts.size != 4 || parts.any { it !in 0..255 }) return false
    val (a, b) = parts
    return a == 10 || a == 127 || (a == 172 && b in 16..31) || (a == 192 && b == 168) ||
        (a == 169 && b == 254) || (a == 100 && b in 64..127)
}
