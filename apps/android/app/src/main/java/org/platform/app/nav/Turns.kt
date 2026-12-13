package org.platform.app.nav

/**
 * De soort afslag van een stap (puur, getest in NavLogicTest): uit het manoeuvretype van Valhalla
 * (`Step.type`), voor het pijltje en voor Android Auto (auto/).
 */
enum class Turn {
    DEPART, STRAIGHT, SLIGHT_LEFT, SLIGHT_RIGHT, LEFT, RIGHT, SHARP_LEFT, SHARP_RIGHT,
    UTURN_LEFT, UTURN_RIGHT, KEEP_LEFT, KEEP_RIGHT, RAMP_LEFT, RAMP_RIGHT, EXIT_LEFT, EXIT_RIGHT,
    MERGE, ROUNDABOUT_ENTER, ROUNDABOUT_EXIT, FERRY, DESTINATION, DESTINATION_LEFT, DESTINATION_RIGHT,
    NAME_CHANGE, UNKNOWN,
    ;

    companion object {
        /** Valhalla (directions: maneuver.type) → Turn. */
        fun of(valhalla: Int): Turn = when (valhalla) {
            1, 2, 3 -> DEPART
            4 -> DESTINATION
            5 -> DESTINATION_RIGHT
            6 -> DESTINATION_LEFT
            7 -> NAME_CHANGE
            8, 17, 22 -> STRAIGHT
            9 -> SLIGHT_RIGHT
            10 -> RIGHT
            11 -> SHARP_RIGHT
            12 -> UTURN_RIGHT
            13 -> UTURN_LEFT
            14 -> SHARP_LEFT
            15 -> LEFT
            16 -> SLIGHT_LEFT
            18 -> RAMP_RIGHT
            19 -> RAMP_LEFT
            20 -> EXIT_RIGHT
            21 -> EXIT_LEFT
            23 -> KEEP_RIGHT
            24 -> KEEP_LEFT
            25, 37, 38 -> MERGE
            26 -> ROUNDABOUT_ENTER
            27 -> ROUNDABOUT_EXIT
            28, 29 -> FERRY
            else -> UNKNOWN
        }
    }

    /** Het pijltje: een van de iconen in res/drawable (ic_turn_*). */
    val icon: String
        get() = when (this) {
            SLIGHT_LEFT, KEEP_LEFT, RAMP_LEFT, EXIT_LEFT -> "slight_left"
            SLIGHT_RIGHT, KEEP_RIGHT, RAMP_RIGHT, EXIT_RIGHT -> "slight_right"
            LEFT, SHARP_LEFT -> "left"
            RIGHT, SHARP_RIGHT -> "right"
            UTURN_LEFT, UTURN_RIGHT -> "uturn"
            ROUNDABOUT_ENTER, ROUNDABOUT_EXIT -> "roundabout"
            DESTINATION, DESTINATION_LEFT, DESTINATION_RIGHT -> "destination"
            else -> "straight"
        }
}
