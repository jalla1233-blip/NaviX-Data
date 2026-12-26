#!/usr/bin/env python3
"""Build NaviX Germany search SQLite from Geofabrik OSM data."""
import os
import re
import sqlite3
import unicodedata
import urllib.request
import hashlib
import json
import datetime
import osmium

PBF = os.environ.get("OSM_PBF", "germany-latest.osm.pbf")
OUT = os.environ.get("OUT_DB", "Germany.sqlite")
DATA_VERSION = int(os.environ.get("DATA_VERSION", "2"))
BATCH_SIZE = 10000
PROGRESS_EVERY = 2_000_000

CREATE_SQL = """
CREATE TABLE search_items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    display_name TEXT,
    category TEXT,
    lat REAL NOT NULL,
    lon REAL NOT NULL
);
"""

def normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    value = "".join(c if c.isalnum() else " " for c in value)
    return re.sub(r"\s+", " ", value).strip()

def first_value(tags, *keys):
    for key in keys:
        value = tags.get(key)
        if value and value.strip():
            return value.strip()
    return ""

def category(tags):
    # Keep useful feature types so the Android app can rank cities and shops.
    for key in ("place", "shop", "amenity", "tourism", "leisure",
                "healthcare", "public_transport", "railway", "office",
                "craft", "historic", "sport", "highway", "building"):
        value = tags.get(key)
        if value:
            return key + ":" + value
    return "place"

class Builder(osmium.SimpleHandler):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.rows = []
        self.count = 0
        self.seen = 0

    def progress(self):
        self.seen += 1
        if self.seen % PROGRESS_EVERY == 0:
            print(
                f"Scanned {self.seen:,} OSM objects; "
                f"queued {self.count + len(self.rows):,} search records...",
                flush=True
            )

    def add(self, osm_id, prefix, tags, lat, lon):
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return

        # Include ordinary names, German names, and shop brand/operator tags.
        name = first_value(
            tags, "name", "name:de", "official_name", "short_name",
            "brand", "operator"
        )

        street = first_value(tags, "addr:street", "addr:place")
        house = first_value(tags, "addr:housenumber")
        postcode = first_value(tags, "addr:postcode")
        city = first_value(tags, "addr:city", "addr:town", "addr:village")
        district = first_value(tags, "addr:district", "addr:suburb", "addr:quarter")
        state = first_value(tags, "addr:state")
        full_address = first_value(tags, "addr:full")
        address_parts = [x for x in (street, house, postcode, city, district) if x]
        address = " ".join(address_parts)

        # Address-only OSM objects must also be searchable, even without a name.
        if not name:
            name = full_address or address
        if not name:
            return

        # normalized_name doubles as a compact search document: aliases, brand,
        # street, house number, postcode and locality are searchable as well.
        search_parts = [
            name,
            first_value(tags, "name", "name:de", "official_name"),
            first_value(tags, "brand"),
            first_value(tags, "brand:en"),
            first_value(tags, "operator"),
            first_value(tags, "alt_name"),
            first_value(tags, "short_name"),
            full_address,
            street,
            house,
            postcode,
            city,
            district,
            state
        ]
        searchable = normalize(" ".join(x for x in search_parts if x))
        display = name
        if address and address.lower() not in name.lower():
            display += ", " + address

        item_id = int(osm_id) + prefix
        self.rows.append((
            item_id, name, searchable, display,
            category(tags), float(lat), float(lon)
        ))

        if len(self.rows) >= BATCH_SIZE:
            self.flush()

    def flush(self):
        if self.rows:
            self.conn.executemany(
                "INSERT OR REPLACE INTO search_items VALUES (?,?,?,?,?,?,?)",
                self.rows
            )
            self.count += len(self.rows)
            self.rows.clear()

    def node(self, n):
        self.progress()
        if n.location.valid():
            self.add(n.id, 0, n.tags, n.location.lat, n.location.lon)

    def way(self, w):
        self.progress()
        # Calculate a representative point without allocating a temporary
        # list for every way. This keeps peak Python memory much lower.
        lat_sum = 0.0
        lon_sum = 0.0
        coord_count = 0
        for nd in w.nodes:
            if nd.location.valid():
                lat_sum += nd.lat
                lon_sum += nd.lon
                coord_count += 1
        if coord_count == 0:
            return
        lat = lat_sum / coord_count
        lon = lon_sum / coord_count
        self.add(w.id, 2_000_000_000_000_000, w.tags, lat, lon)

def main():
    if not os.path.exists(PBF):
        url = "https://download.geofabrik.de/europe/germany-latest.osm.pbf"
        print("Downloading", url, flush=True)
        urllib.request.urlretrieve(url, PBF)

    if os.path.exists(OUT):
        os.remove(OUT)

    conn = sqlite3.connect(OUT)
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-200000")
    conn.executescript(CREATE_SQL)

    builder = Builder(conn)
    print("Parsing Germany OSM extract (named objects and address objects)...", flush=True)
    builder.apply_file(PBF, locations=True)
    builder.flush()
    conn.commit()

    print(f"Creating search indexes for {builder.count:,} records...", flush=True)
    conn.execute("CREATE INDEX idx_search_items_normalized_name ON search_items(normalized_name)")
    conn.execute("CREATE INDEX idx_search_items_category ON search_items(category)")
    conn.execute("CREATE INDEX idx_search_items_coordinates ON search_items(lat, lon)")
    conn.commit()

    conn.execute("ANALYZE")
    conn.commit()

    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    count = conn.execute("SELECT COUNT(*) FROM search_items").fetchone()[0]
    conn.close()

    if integrity != "ok" or count == 0:
        raise RuntimeError(
            f"Database validation failed: integrity={integrity}, rows={count}"
        )

    h = hashlib.sha256()
    with open(OUT, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)

    metadata = {
        "dataVersion": DATA_VERSION,
        "lastUpdated": datetime.date.today().isoformat(),
        "countries": {
            "DE": {
                "name": "Deutschland",
                "version": DATA_VERSION,
                "file": "countries/Germany.sqlite",
                "sha256": h.hexdigest(),
                "downloadUrl": "https://github.com/jalla1233-blip/NaviX-Data/releases/download/germany-search-data/Germany.sqlite",
                "license": "ODbL-1.0",
                "attribution": "© OpenStreetMap contributors"
            }
        }
    }

    with open("manifest.generated.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(
        f"Built {count} search records; SHA256={h.hexdigest()}; "
        f"size={os.path.getsize(OUT)} bytes",
        flush=True
    )

if __name__ == "__main__":
    main()
