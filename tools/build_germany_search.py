#!/usr/bin/env python3
"""Build NaviX Germany search SQLite from a public Geofabrik OSM PBF extract."""
import os, re, sqlite3, unicodedata, urllib.request, hashlib, json, datetime
import osmium

PBF = os.environ.get("OSM_PBF", "germany-latest.osm.pbf")
OUT = os.environ.get("OUT_DB", "Germany.sqlite")
BATCH_SIZE = 5000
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
CREATE INDEX idx_search_items_normalized_name ON search_items(normalized_name);
CREATE INDEX idx_search_items_category ON search_items(category);
CREATE INDEX idx_search_items_coordinates ON search_items(lat, lon);
"""

def normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    value = "".join(c if c.isalnum() else " " for c in value)
    return re.sub(r"\\s+", " ", value).strip()

def category(tags):
    for key in ("amenity", "shop", "tourism", "leisure", "healthcare",
                "public_transport", "railway", "place", "building", "office",
                "craft", "historic", "sport", "highway"):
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

    def add(self, osm_id, prefix, tags, lat, lon):
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return
        name = tags.get("name") or tags.get("name:de") or tags.get("official_name") or tags.get("short_name")
        if not name or not name.strip():
            return
        name = name.strip()
        address = " ".join(x for x in (
            tags.get("addr:street"), tags.get("addr:housenumber"),
            tags.get("addr:postcode"), tags.get("addr:city")
        ) if x)
        display = name + (", " + address if address else "")
        # Separate OSM object types while retaining a stable SQLite INTEGER key.
        item_id = int(osm_id) + prefix
        self.rows.append((item_id, name, normalize(name), display, category(tags), lat, lon))
        if len(self.rows) >= BATCH_SIZE:
            self.flush()

    def flush(self):
        if self.rows:
            self.conn.executemany(
                "INSERT OR REPLACE INTO search_items VALUES (?,?,?,?,?,?,?)", self.rows
            )
            self.count += len(self.rows)
            self.rows.clear()

    def node(self, n):
        if n.location.valid():
            self.add(n.id, 0, n.tags, n.location.lat, n.location.lon)

    def way(self, w):
        # Use the mean of valid node coordinates as a robust, inexpensive representative point.
        coords = [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
        if not coords:
            return
        lat = sum(p[0] for p in coords) / len(coords)
        lon = sum(p[1] for p in coords) / len(coords)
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
    conn.executescript(CREATE_SQL)
    builder = Builder(conn)
    builder.apply_file(PBF, locations=True)
    builder.flush()
    conn.commit()
    conn.execute("ANALYZE")
    conn.commit()
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    count = conn.execute("SELECT COUNT(*) FROM search_items").fetchone()[0]
    conn.close()
    if integrity != "ok" or count == 0:
        raise RuntimeError(f"Database validation failed: integrity={integrity}, rows={count}")
    h = hashlib.sha256()
    with open(OUT, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    metadata = {
        "dataVersion": 1,
        "lastUpdated": datetime.date.today().isoformat(),
        "countries": {"DE": {
            "name": "Deutschland",
            "version": 1,
            "file": "countries/Germany.sqlite",
            "sha256": h.hexdigest(),
            "downloadUrl": "https://github.com/jalla1233-blip/NaviX-Data/releases/download/germany-search-data/Germany.sqlite",
            "license": "ODbL-1.0",
            "attribution": "© OpenStreetMap contributors"
        }}
    }
    with open("manifest.generated.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
        f.write("\\n")
    print(f"Built {count} search records; SHA256={h.hexdigest()}; size={os.path.getsize(OUT)} bytes")

if __name__ == "__main__":
    main()
