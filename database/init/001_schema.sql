CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS postgis_raster;

CREATE TABLE IF NOT EXISTS weather_cache (
    cache_key text PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('dataframe', 'raw')),
    payload jsonb NOT NULL,
    province text,
    district text,
    forecast_days integer,
    purpose text,
    schema_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS weather_cache_scope_idx
    ON weather_cache (province, forecast_days, district);
CREATE INDEX IF NOT EXISTS weather_cache_expiry_idx ON weather_cache (expires_at);

CREATE TABLE IF NOT EXISTS alerts (
    province text NOT NULL,
    district text NOT NULL,
    forecast_days integer NOT NULL,
    alert_text text NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (province, district, forecast_days)
);
CREATE INDEX IF NOT EXISTS alerts_expiry_idx ON alerts (expires_at);

CREATE TABLE IF NOT EXISTS forecast_runs (
    run_id text PRIMARY KEY,
    provider text NOT NULL,
    location_id text NOT NULL,
    province text NOT NULL,
    district text NOT NULL,
    location geometry(Point, 4326) NOT NULL,
    timezone text NOT NULL,
    requested_days integer NOT NULL,
    retrieved_at timestamptz NOT NULL,
    fresh_until timestamptz NOT NULL,
    usable_until timestamptz NOT NULL,
    payload jsonb NOT NULL,
    quality jsonb NOT NULL,
    checksum text NOT NULL,
    source_url text NOT NULL,
    schema_version integer NOT NULL DEFAULT 1,
    corroboration jsonb,
    UNIQUE (location_id, requested_days, checksum)
);
CREATE INDEX IF NOT EXISTS forecast_runs_latest_idx
    ON forecast_runs (location_id, requested_days, retrieved_at DESC);
CREATE INDEX IF NOT EXISTS forecast_runs_location_gix
    ON forecast_runs USING gist (location);

CREATE TABLE IF NOT EXISTS forecast_refresh_leases (
    location_id text NOT NULL,
    forecast_days integer NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (location_id, forecast_days)
);

CREATE TABLE IF NOT EXISTS hazard_findings (
    fingerprint text PRIMARY KEY,
    finding_id text NOT NULL,
    location_id text NOT NULL,
    onset timestamptz NOT NULL,
    document jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS hazard_findings_location_onset_idx
    ON hazard_findings (location_id, onset);

CREATE TABLE IF NOT EXISTS warning_events (
    event_id text PRIMARY KEY,
    dedupe_fingerprint text NOT NULL UNIQUE,
    active_version integer NOT NULL,
    current_status text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    document jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS warning_versions (
    event_id text NOT NULL REFERENCES warning_events(event_id) ON DELETE CASCADE,
    version integer NOT NULL,
    status text NOT NULL,
    created_at timestamptz NOT NULL,
    document jsonb NOT NULL,
    PRIMARY KEY (event_id, version)
);

CREATE TABLE IF NOT EXISTS pmd_raster_products (
    product_id uuid PRIMARY KEY,
    model text NOT NULL,
    variable text NOT NULL,
    unit text NOT NULL,
    run_time timestamptz NOT NULL,
    valid_time timestamptz NOT NULL,
    lead_hours integer NOT NULL,
    source_url text NOT NULL,
    checksum text NOT NULL,
    srid integer NOT NULL DEFAULT 4326,
    raster raster NOT NULL,
    footprint geometry(Polygon, 4326) NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (model, variable, run_time, valid_time, checksum)
);
CREATE INDEX IF NOT EXISTS pmd_raster_products_lookup_idx
    ON pmd_raster_products (model, variable, run_time DESC, valid_time);
CREATE INDEX IF NOT EXISTS pmd_raster_products_footprint_gix
    ON pmd_raster_products USING gist (footprint);
CREATE INDEX IF NOT EXISTS pmd_raster_products_raster_gix
    ON pmd_raster_products USING gist (ST_ConvexHull(raster));
