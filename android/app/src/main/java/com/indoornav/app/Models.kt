package com.indoornav.app

/** A position in building coordinates (metres, x = east, y = north) on one floor (0 = Floor 1). */
data class PlacePoint(val x: Double, val y: Double, val floor: Int)

/** An estimated person pose. headingDeg is the building heading (degrees, 0 = +x/east, counter-clockwise). */
data class Pose(val x: Double, val y: Double, val floor: Int, val headingDeg: Double)

data class Place(val id: String, val name: String, val floor: Int, val type: String)

data class FloorInfo(val index: Int, val label: String)

data class BuildingInfo(val id: String, val name: String, val floors: List<FloorInfo>)

/** The parts of the backend's /state answer that the app needs. */
data class NavState(
    val msgId: Long,
    val message: String,
    val alert: String,
    val navState: String,
    val x: Double,
    val y: Double,
    val floor: Int,
    val floorLabel: String,
    val percent: Double,
    val sensorStatus: String,
    val external: Boolean,
    val pathClear: Boolean? = null,      // true only when a FRESH valid sensor reading says so; null = unknown
    val location: String = "",
    val currentStep: String = "",
    val routeId: Long = 0L,
)

/** Destination categories shown in the app. nearestQuery lets the backend pick the nearest matching place. */
data class Category(val label: String, val types: Set<String>, val nearestLabel: String?, val nearestQuery: String?)

object Categories {
    val ALL: List<Category> = listOf(
        Category("Any place", emptySet(), null, null),
        Category("Toilets", setOf("restroom"), "Nearest toilet", "Restroom"),
        Category("Classrooms", setOf("classroom"), null, null),
        Category("Library", setOf("library"), null, null),
        Category("Exits", setOf("exit", "entrance"), "Nearest exit", "exit"),
        Category("Offices", setOf("office", "reception"), null, null),
        Category("Labs", setOf("computer_lab"), null, null),
    )

    fun placesFor(category: Category, places: List<Place>): List<Place> =
        if (category.types.isEmpty()) places.filter { it.type != "stairwell" && it.type != "elevator" }
        else places.filter { it.type in category.types }
}
