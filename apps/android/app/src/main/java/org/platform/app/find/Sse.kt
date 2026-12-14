package org.platform.app.find

/** Eén gebeurtenis uit een SSE-stroom: het type (event:) en de data. */
data class SseEvent(val type: String, val data: String)

/**
 * Leest een SSE-stroom (text/event-stream) regel per regel: "event:" en "data:", een lege regel
 * sluit een gebeurtenis af, een regel met ":" vooraan is commentaar (de pings van de server).
 * Puur, getest in PureTest.
 */
class SseReader {
    private var type = ""
    private val data = StringBuilder()
    private var has = false

    /** De gebeurtenis die deze regel afsluit, of null. */
    fun line(line: String): SseEvent? {
        if (line.isEmpty()) {
            val event = if (has) SseEvent(type.ifEmpty { "message" }, data.toString()) else null
            type = ""
            data.setLength(0)
            has = false
            return event
        }
        if (line.startsWith(":")) return null
        val colon = line.indexOf(':')
        val field = if (colon < 0) line else line.substring(0, colon)
        var value = if (colon < 0) "" else line.substring(colon + 1)
        if (value.startsWith(" ")) value = value.substring(1)
        when (field) {
            "event" -> type = value
            "data" -> {
                if (has) data.append('\n')
                data.append(value)
                has = true
            }
        }
        return null
    }
}
