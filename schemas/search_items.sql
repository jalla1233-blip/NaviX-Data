CREATE TABLE IF NOT EXISTS search_items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    display_name TEXT,
    category TEXT,
    lat REAL NOT NULL,
    lon REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_search_items_normalized_name
    ON search_items(normalized_name);

CREATE INDEX IF NOT EXISTS idx_search_items_category
    ON search_items(category);

CREATE INDEX IF NOT EXISTS idx_search_items_coordinates
    ON search_items(lat, lon);
