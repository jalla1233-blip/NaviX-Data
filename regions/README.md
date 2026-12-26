# NaviX regional search packages

The regional builder creates separate SQLite databases for each Bundesland directly from the Germany OpenStreetMap PBF extract. It does not create one oversized Germany-wide SQLite file.

Run **Build regional NaviX search packages** manually with `regions=DE-BY` for Bavaria, or `regions=ALL` for all 16 states. Multiple codes can be comma-separated.

Each state has its own gzip release asset, raw and compressed SHA-256, sizes, record count and independent version in `manifest.json`. The builder routes OSM objects by their representative point into the corresponding Bundesland polygon and checks every SQLite database with `PRAGMA integrity_check`. The workflow blocks any compressed asset at or above GitHub's 2 GiB limit.

Android integration is still required: the app must read `manifest.regions`, compare installed region versions, download only changed packages, verify the compressed checksum, decompress, verify the raw checksum, validate SQLite, and atomically activate the new database while retaining the previous one until success.

Data: © OpenStreetMap contributors, ODbL-1.0.