# NaviX regional search packages

The existing Germany-wide search database remains available as `countries/Germany.sqlite`.
Regional packages are published independently under the `regions` manifest object.

## Bayern (DE-BY)

- Built from the current Germany-wide SQLite search database.
- Filtered using the Bundesland polygon (not a rectangular bounding box).
- Contains the same `search_items` schema plus a `region_metadata` table.
- Each regional package has its own version, SHA-256 checksum, download URL and record count.
- A regional update must be downloaded to a temporary file, checksum-verified, checked with SQLite `PRAGMA integrity_check`, and only then atomically activated by the Android app. Keep the previous package until activation succeeds.

The regional workflow is deliberately manual. Run it only after the Germany-wide database build has completed and the new `Germany.sqlite` release asset is available.

## Data attribution

Search data: © OpenStreetMap contributors, ODbL-1.0.
Boundary source: GIS-DATA via deutschlandGeoJSON (Unlicense repository).
