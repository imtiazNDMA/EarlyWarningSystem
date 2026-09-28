-- migrate:up
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS postgis_raster;

CREATE TABLE weather_cache (
    cache_key text PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('dataframe', 'raw')),
    payload jsonb NOT NULL,
    province text,
    district text,
    forecast_days integer CHECK (forecast_days BETWEEN 1 AND 15),
    purpose text,
    schema_version integer NOT NULL DEFAULT 1 CHECK (schema_version > 0),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > created_at)
);
CREATE INDEX weather_cache_scope_idx
    ON weather_cache (province, forecast_days, district);
CREATE INDEX weather_cache_expiry_idx ON weather_cache (expires_at);

CREATE TABLE alerts (
    province text NOT NULL,
    district text NOT NULL,
    forecast_days integer NOT NULL CHECK (forecast_days BETWEEN 1 AND 15),
    alert_text text NOT NULL,
    schema_version integer NOT NULL DEFAULT 1 CHECK (schema_version > 0),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (province, district, forecast_days),
    CHECK (expires_at > created_at)
);
CREATE INDEX alerts_expiry_idx ON alerts (expires_at);

CREATE TABLE forecast_runs (
    run_id text PRIMARY KEY,
    provider text NOT NULL,
    location_id text NOT NULL,
    province text NOT NULL,
    district text NOT NULL,
    location geometry(Point, 4326) NOT NULL,
    timezone text NOT NULL,
    requested_days integer NOT NULL CHECK (requested_days BETWEEN 1 AND 15),
    retrieved_at timestamptz NOT NULL,
    fresh_until timestamptz NOT NULL,
    usable_until timestamptz NOT NULL,
    payload jsonb NOT NULL,
    quality jsonb NOT NULL,
    checksum text NOT NULL,
    source_url text NOT NULL,
    schema_version integer NOT NULL DEFAULT 1 CHECK (schema_version > 0),
    corroboration jsonb,
    UNIQUE (location_id, requested_days, checksum),
    CHECK (fresh_until >= retrieved_at),
    CHECK (usable_until >= fresh_until)
);
CREATE INDEX forecast_runs_latest_idx
    ON forecast_runs (location_id, requested_days, retrieved_at DESC);
CREATE INDEX forecast_runs_location_gix
    ON forecast_runs USING gist (location);

CREATE TABLE forecast_refresh_leases (
    location_id text NOT NULL,
    forecast_days integer NOT NULL CHECK (forecast_days BETWEEN 1 AND 15),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (location_id, forecast_days)
);

CREATE TABLE hazard_findings (
    fingerprint text PRIMARY KEY,
    finding_id text NOT NULL UNIQUE,
    location_id text NOT NULL,
    onset timestamptz NOT NULL,
    document jsonb NOT NULL
);
CREATE INDEX hazard_findings_location_onset_idx
    ON hazard_findings (location_id, onset);

CREATE TABLE warning_events (
    event_id text PRIMARY KEY,
    dedupe_fingerprint text NOT NULL UNIQUE,
    active_version integer NOT NULL CHECK (active_version > 0),
    current_status text NOT NULL CHECK (
        current_status IN (
            'candidate', 'under_review', 'approved', 'published', 'updated',
            'cancelled', 'expired', 'rejected', 'failed'
        )
    ),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    document jsonb NOT NULL,
    CHECK (updated_at >= created_at)
);

CREATE TABLE warning_versions (
    event_id text NOT NULL REFERENCES warning_events(event_id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL CHECK (
        status IN (
            'candidate', 'under_review', 'approved', 'published', 'updated',
            'cancelled', 'expired', 'rejected', 'failed'
        )
    ),
    created_at timestamptz NOT NULL,
    document jsonb NOT NULL,
    PRIMARY KEY (event_id, version)
);

CREATE TABLE pmd_raster_products (
    product_id uuid PRIMARY KEY,
    model text NOT NULL,
    variable text NOT NULL,
    unit text NOT NULL,
    run_time timestamptz NOT NULL,
    valid_time timestamptz NOT NULL,
    lead_hours integer NOT NULL CHECK (lead_hours >= 0),
    source_url text NOT NULL,
    checksum text NOT NULL,
    srid integer NOT NULL DEFAULT 4326 CHECK (srid > 0),
    raster raster NOT NULL,
    footprint geometry(Polygon, 4326) NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (model, variable, run_time, valid_time, checksum),
    CHECK (valid_time >= run_time)
);
CREATE INDEX pmd_raster_products_lookup_idx
    ON pmd_raster_products (model, variable, run_time DESC, valid_time);
CREATE INDEX pmd_raster_products_footprint_gix
    ON pmd_raster_products USING gist (footprint);
CREATE INDEX pmd_raster_products_raster_gix
    ON pmd_raster_products USING gist (ST_ConvexHull(raster));

-- migrate:down
DROP TABLE IF EXISTS pmd_raster_products;
DROP TABLE IF EXISTS warning_versions;
DROP TABLE IF EXISTS warning_events;
DROP TABLE IF EXISTS hazard_findings;
DROP TABLE IF EXISTS forecast_refresh_leases;
DROP TABLE IF EXISTS forecast_runs;
DROP TABLE IF EXISTS alerts;
DROP TABLE IF EXISTS weather_cache;
