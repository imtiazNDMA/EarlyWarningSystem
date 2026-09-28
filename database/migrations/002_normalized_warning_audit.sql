-- migrate:up
ALTER TABLE warning_versions
    ADD COLUMN finding_id text,
    ADD COLUMN finding_fingerprint text,
    ADD COLUMN hazard_type text,
    ADD COLUMN severity text,
    ADD COLUMN certainty text,
    ADD COLUMN urgency text,
    ADD COLUMN location_id text,
    ADD COLUMN onset timestamptz,
    ADD COLUMN expiry timestamptz,
    ADD COLUMN rule_version text,
    ADD COLUMN created_by text,
    ADD COLUMN reason text,
    ADD COLUMN supersedes_version integer;

UPDATE warning_versions SET
    finding_id = document->>'finding_id',
    finding_fingerprint = document->>'finding_fingerprint',
    hazard_type = document->>'hazard_type',
    severity = document->>'severity',
    certainty = document->>'certainty',
    urgency = document->>'urgency',
    location_id = document->>'location_id',
    onset = (document->>'onset')::timestamptz,
    expiry = (document->>'expiry')::timestamptz,
    rule_version = document->>'rule_version',
    created_by = document->>'created_by',
    reason = document->>'reason',
    supersedes_version = (document->>'supersedes_version')::integer;

ALTER TABLE warning_versions
    ALTER COLUMN finding_id SET NOT NULL,
    ALTER COLUMN finding_fingerprint SET NOT NULL,
    ALTER COLUMN hazard_type SET NOT NULL,
    ALTER COLUMN severity SET NOT NULL,
    ALTER COLUMN certainty SET NOT NULL,
    ALTER COLUMN urgency SET NOT NULL,
    ALTER COLUMN location_id SET NOT NULL,
    ALTER COLUMN onset SET NOT NULL,
    ALTER COLUMN expiry SET NOT NULL,
    ALTER COLUMN rule_version SET NOT NULL,
    ALTER COLUMN created_by SET NOT NULL,
    ADD CONSTRAINT warning_versions_hazard_type_check CHECK (
        hazard_type IN (
            'extreme_heat', 'extreme_cold', 'heavy_rain',
            'flash_flood_proxy', 'wind', 'thunderstorm', 'snow', 'fog',
            'compound'
        )
    ),
    ADD CONSTRAINT warning_versions_severity_check CHECK (
        severity IN ('advisory', 'warning', 'severe', 'extreme')
    ),
    ADD CONSTRAINT warning_versions_certainty_check CHECK (
        certainty IN ('low', 'moderate', 'high', 'very_high')
    ),
    ADD CONSTRAINT warning_versions_urgency_check CHECK (
        urgency IN ('immediate', 'early', 'later', 'outlook')
    ),
    ADD CONSTRAINT warning_versions_validity_check CHECK (expiry > onset),
    ADD CONSTRAINT warning_versions_supersedes_check CHECK (
        (version = 1 AND supersedes_version IS NULL)
        OR (version > 1 AND supersedes_version = version - 1)
    ),
    ADD CONSTRAINT warning_versions_finding_fk FOREIGN KEY (finding_fingerprint)
        REFERENCES hazard_findings(fingerprint) ON DELETE RESTRICT;

CREATE INDEX warning_versions_operational_idx ON warning_versions (
    status, hazard_type, severity, certainty, urgency, location_id, onset, expiry
);
CREATE INDEX warning_versions_finding_idx
    ON warning_versions (finding_fingerprint);

CREATE TABLE warning_source_runs (
    event_id text NOT NULL,
    version integer NOT NULL,
    source_run_id text NOT NULL,
    PRIMARY KEY (event_id, version, source_run_id),
    FOREIGN KEY (event_id, version)
        REFERENCES warning_versions(event_id, version) ON DELETE RESTRICT,
    FOREIGN KEY (source_run_id)
        REFERENCES forecast_runs(run_id) ON DELETE RESTRICT
);
CREATE INDEX warning_source_runs_run_idx ON warning_source_runs (source_run_id);

CREATE TABLE warning_approvals (
    event_id text NOT NULL,
    version integer NOT NULL,
    sequence integer NOT NULL CHECK (sequence > 0),
    actor_id text NOT NULL,
    role text NOT NULL CHECK (
        role IN ('system', 'analyst', 'approver', 'publisher', 'admin')
    ),
    decision text NOT NULL,
    reason text NOT NULL CHECK (length(trim(reason)) > 0),
    decided_at timestamptz NOT NULL,
    PRIMARY KEY (event_id, version, sequence),
    FOREIGN KEY (event_id, version)
        REFERENCES warning_versions(event_id, version) ON DELETE RESTRICT
);
CREATE INDEX warning_approvals_actor_idx
    ON warning_approvals (actor_id, decided_at);

CREATE TABLE warning_audit_events (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id text NOT NULL REFERENCES warning_events(event_id) ON DELETE RESTRICT,
    version integer NOT NULL,
    action text NOT NULL CHECK (
        action IN ('candidate_created', 'status_transition')
    ),
    from_status text,
    to_status text NOT NULL,
    actor_id text NOT NULL,
    actor_role text NOT NULL CHECK (
        actor_role IN ('system', 'analyst', 'approver', 'publisher', 'admin')
    ),
    reason text,
    occurred_at timestamptz NOT NULL,
    source_run_ids text[] NOT NULL DEFAULT '{}',
    snapshot jsonb NOT NULL,
    FOREIGN KEY (event_id, version)
        REFERENCES warning_versions(event_id, version) ON DELETE RESTRICT
);
CREATE INDEX warning_audit_events_event_idx
    ON warning_audit_events (event_id, audit_id);

CREATE FUNCTION reject_immutable_warning_history() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END;
$$;

CREATE TRIGGER warning_versions_append_only
    BEFORE UPDATE OR DELETE ON warning_versions
    FOR EACH ROW EXECUTE FUNCTION reject_immutable_warning_history();
CREATE TRIGGER warning_source_runs_append_only
    BEFORE UPDATE OR DELETE ON warning_source_runs
    FOR EACH ROW EXECUTE FUNCTION reject_immutable_warning_history();
CREATE TRIGGER warning_approvals_append_only
    BEFORE UPDATE OR DELETE ON warning_approvals
    FOR EACH ROW EXECUTE FUNCTION reject_immutable_warning_history();
CREATE TRIGGER warning_audit_events_append_only
    BEFORE UPDATE OR DELETE ON warning_audit_events
    FOR EACH ROW EXECUTE FUNCTION reject_immutable_warning_history();

-- migrate:down
DROP TRIGGER IF EXISTS warning_audit_events_append_only ON warning_audit_events;
DROP TRIGGER IF EXISTS warning_approvals_append_only ON warning_approvals;
DROP TRIGGER IF EXISTS warning_source_runs_append_only ON warning_source_runs;
DROP TRIGGER IF EXISTS warning_versions_append_only ON warning_versions;
DROP FUNCTION IF EXISTS reject_immutable_warning_history();
DROP TABLE IF EXISTS warning_audit_events;
DROP TABLE IF EXISTS warning_approvals;
DROP TABLE IF EXISTS warning_source_runs;
DROP INDEX IF EXISTS warning_versions_finding_idx;
DROP INDEX IF EXISTS warning_versions_operational_idx;
ALTER TABLE warning_versions
    DROP CONSTRAINT IF EXISTS warning_versions_finding_fk,
    DROP CONSTRAINT IF EXISTS warning_versions_supersedes_check,
    DROP CONSTRAINT IF EXISTS warning_versions_validity_check,
    DROP CONSTRAINT IF EXISTS warning_versions_urgency_check,
    DROP CONSTRAINT IF EXISTS warning_versions_certainty_check,
    DROP CONSTRAINT IF EXISTS warning_versions_severity_check,
    DROP CONSTRAINT IF EXISTS warning_versions_hazard_type_check,
    DROP COLUMN IF EXISTS supersedes_version,
    DROP COLUMN IF EXISTS reason,
    DROP COLUMN IF EXISTS created_by,
    DROP COLUMN IF EXISTS rule_version,
    DROP COLUMN IF EXISTS expiry,
    DROP COLUMN IF EXISTS onset,
    DROP COLUMN IF EXISTS location_id,
    DROP COLUMN IF EXISTS urgency,
    DROP COLUMN IF EXISTS certainty,
    DROP COLUMN IF EXISTS severity,
    DROP COLUMN IF EXISTS hazard_type,
    DROP COLUMN IF EXISTS finding_fingerprint,
    DROP COLUMN IF EXISTS finding_id;
