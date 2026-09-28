-- 003_api_usage_tracking.sql
-- Tracks external API call attempts for quota monitoring.

CREATE TABLE IF NOT EXISTS api_call_attempts (
    id              BIGSERIAL PRIMARY KEY,
    provider        TEXT NOT NULL,
    district        TEXT NOT NULL DEFAULT '',
    status_code     INTEGER,
    elapsed_ms      INTEGER NOT NULL DEFAULT 0,
    success         BOOLEAN NOT NULL DEFAULT TRUE,
    error_message   TEXT,
    called_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    called_date     DATE NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')
);

CREATE INDEX IF NOT EXISTS idx_api_call_provider_date
    ON api_call_attempts (provider, called_date);

CREATE INDEX IF NOT EXISTS idx_api_call_called_at
    ON api_call_attempts (called_at);

COMMENT ON TABLE api_call_attempts IS 'External API call log for quota and diagnostics.';
COMMENT ON COLUMN api_call_attempts.provider IS 'API provider key (open-meteo, open-meteo-ensemble, lm-studio).';
COMMENT ON COLUMN api_call_attempts.success IS 'TRUE if the call got a 2xx response.';
COMMENT ON COLUMN api_call_attempts.called_date IS 'UTC date of the call, for daily quota queries.';
