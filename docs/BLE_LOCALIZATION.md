# BLE beacons and other localization options (investigation only)

**Status: NOT implemented, NOT tested.** The app today positions the person by dead reckoning (phone steps + compass)
or by a simulation. Nothing in this repository scans for beacons.

## Where it would plug in
`/phone/pose` already accepts any position estimate and a `source` label, and snaps it to the route. A beacon-based
estimate would be sent through the same endpoint (for example `source=ble`), so the backend, viewer and speech need no change.

## Options
| Option | Needs | Known limits (general knowledge, not measured here) |
| --- | --- | --- |
| BLE RSSI proximity ("nearest beacon, floor and room") | Beacons per corridor/junction, a survey of their coordinates, `BLUETOOTH_SCAN` permission | Coarse (metres); signal changes with people and walls. Good for floor and landmark *correction* of dead reckoning drift |
| BLE RSSI fingerprinting | A site survey of readings on a grid | Needs re-survey when the building changes |
| Wi-Fi RTT (802.11mc) | Supporting access points and phones | Few buildings have them |
| UWB / BLE direction finding | Special hardware | Cost |
| ARCore / camera visual positioning | Camera, good lighting, a map of the building | Not suited to a blind user holding the phone loosely; not evaluated |

## Suggested first step (if wanted)
Use beacons only as **landmarks**: when a beacon at a known node (a stairwell, a door) is very strong, snap the estimate to that node
and confirm the floor. This corrects drift and floor changes without claiming metre accuracy. It needs physical beacons
(ESP32 boards can advertise) and a walk-through test before any accuracy statement can be made.
