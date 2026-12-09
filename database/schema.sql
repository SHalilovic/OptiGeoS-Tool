CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value_json  TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials (
    name                       TEXT PRIMARY KEY,
    material_group             TEXT,
    density_min                REAL,
    density_max                REAL,
    conductivity_min           REAL,
    conductivity_max           REAL,
    conductivity               REAL,
    heat_capacity_min          REAL,
    heat_capacity_max          REAL,
    volumetric_heat_capacity   REAL
);

CREATE TABLE IF NOT EXISTS permeability (
    name    TEXT PRIMARY KEY,
    kf_m_s  TEXT NOT NULL,
    rating  TEXT NOT NULL
);

-- the user's own library entries, e.g. grouts (database/library_store.py)
CREATE TABLE IF NOT EXISTS user_library (
    category    TEXT NOT NULL,
    name        TEXT NOT NULL,
    data_json   TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    PRIMARY KEY (category, name)
);
