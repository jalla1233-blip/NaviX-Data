# NaviX-Data

This repository hosts country-specific SQLite search databases for NaviX.

## Repository layout

- `manifest.json` describes available country datasets and their SHA-256 checksums.
- `countries/` contains downloadable country database files.
- `schemas/search_items.sql` defines the SQLite search table and indexes.

## Germany

The manifest currently reserves `countries/Germany.sqlite`, but the actual database has not yet been generated or published. Its checksum therefore remains `PENDING`. NaviX must not treat the dataset as downloadable until a valid database and real SHA-256 checksum are published.

## Publishing a dataset

1. Generate a SQLite database using `schemas/search_items.sql`.
2. Populate it with licensed, suitable search data.
3. Validate the schema and database integrity.
4. Upload it under the path declared in `manifest.json`.
5. Replace `PENDING` with the actual SHA-256 checksum and increment the country version when appropriate.
