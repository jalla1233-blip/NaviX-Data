#!/usr/bin/env python3
"""Create an independently downloadable regional NaviX search database."""
import argparse
import hashlib
import json
import os
import sqlite3
import urllib.request

from shapely.geometry import Point, shape
from shapely.prepared import prep

BOUNDARIES_URL = (
    "https://raw.githubusercontent.com/isellsoap/deutschlandGeoJSON/"
    "main/2_bundeslaender/4_niedrig.geo.json"
)
REGIONS = {
    "DE-BY": "Bayern",
}
ATTRIBUTION = (
    "Search data: © OpenStreetMap contributors, ODbL-1.0. "
    "Boundary data: GIS-DATA via deutschlandGeoJSON."
)

def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="Germany.sqlite")
    parser.add_argument("--output", default="Bayern.sqlite")
    parser.add_argument("--region", default="DE-BY", choices=REGIONS)
    parser.add_argument("--version", type=int, default=int(os.environ.get("REGION_VERSION", "1")))
    args = parser.parse_args()

    print("Downloading Bundesland boundaries...", flush=True)
    request = urllib.request.Request(
        BOUNDARIES_URL, headers={"User-Agent": "NaviX-Regional-Builder/1.0"}
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        boundary_data = json.load(response)

    feature = next(
        (item for item in boundary_data["features"]
         if item.get("properties", {}).get("id") == args.region),
        None,
    )
    if feature is None:
        raise RuntimeError(f"Boundary {args.region} not found")

    polygon = shape(feature["geometry"])
    prepared = prep(polygon)
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    region_name = REGIONS[args.region]

    if not os.path.isfile(args.source):
        raise FileNotFoundError(args.source)
    if os.path.exists(args.output):
        os.remove(args.output)

    source = sqlite3.connect(f"file:{os.path.abspath(args.source)}?mode=ro", uri=True)
    target = sqlite3.connect(args.output)
    target.execute("PRAGMA journal_mode=OFF")
    target.execute("PRAGMA synchronous=OFF")
    target.execute("PRAGMA temp_store=MEMORY")
    target.executescript("""
        CREATE TABLE search_items (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            display_name TEXT,
            category TEXT,
            lat REAL NOT NULL,
            lon REAL NOT NULL
        );
        CREATE TABLE region_metadata (
            region_code TEXT NOT NULL,
            region_name TEXT NOT NULL,
            version INTEGER NOT NULL,
            attribution TEXT NOT NULL
        );
    """)

    cursor = source.execute(
        "SELECT id,name,normalized_name,display_name,category,lat,lon "
        "FROM search_items WHERE lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?",
        (min_lon, max_lon, min_lat, max_lat),
    )
    inserted = 0
    while True:
        batch = cursor.fetchmany(20000)
        if not batch:
            break
        selected = []
        for row in batch:
            # Exact polygon membership, not a rectangular state approximation.
            if prepared.contains(Point(row[6], row[5])):
                selected.append(row)
        if selected:
            target.executemany(
                "INSERT INTO search_items VALUES (?,?,?,?,?,?,?)", selected
            )
            inserted += len(selected)
        if inserted and inserted % 100000 == 0:
            print(f"Copied {inserted:,} records into {region_name}...", flush=True)

    target.execute(
        "INSERT INTO region_metadata VALUES (?,?,?,?)",
        (args.region, region_name, args.version, ATTRIBUTION),
    )
    target.execute(
        "CREATE INDEX idx_search_items_normalized_name "
        "ON search_items(normalized_name)"
    )
    target.execute(
        "CREATE INDEX idx_search_items_category ON search_items(category)"
    )
    target.execute(
        "CREATE INDEX idx_search_items_coordinates ON search_items(lat,lon)"
    )
    target.commit()
    integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
    count = target.execute("SELECT COUNT(*) FROM search_items").fetchone()[0]
    target.close()
    source.close()

    if integrity != "ok" or count == 0:
        raise RuntimeError(f"Regional database validation failed: {integrity}, rows={count}")

    checksum = sha256_file(args.output)
    metadata = {
        "regionCode": args.region,
        "name": region_name,
        "version": args.version,
        "file": f"regions/{region_name}.sqlite",
        "sha256": checksum,
        "downloadUrl": (
            "https://github.com/jalla1233-blip/NaviX-Data/releases/download/"
            "regional-search-data/Bayern.sqlite"
        ),
        "records": count,
        "sizeBytes": os.path.getsize(args.output),
        "attribution": ATTRIBUTION,
    }
    with open("region.generated.json", "w", encoding="utf-8") as output:
        json.dump(metadata, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(
        f"Created {args.output}: {count:,} records, "
        f"{os.path.getsize(args.output):,} bytes, SHA256={checksum}",
        flush=True,
    )

if __name__ == "__main__":
    main()
