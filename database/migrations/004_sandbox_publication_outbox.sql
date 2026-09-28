-- migrate:up
CREATE TABLE sandbox_publications (
    publication_id text PRIMARY KEY,
    event_id text NOT NULL,
    warning_version integer NOT NULL,
    channel text NOT NULL CHECK (channel = 'operations-dashboard-sandbox'),
    actor_id text NOT NULL,
    published_at timestamptz NOT NULL,
    payload jsonb NOT NULL,
    UNIQUE (event_id, warning_version),
    FOREIGN KEY (event_id, warning_version)
        REFERENCES warning_versions(event_id, version) ON DELETE RESTRICT
);

CREATE TABLE sandbox_delivery_outbox (
    message_id text PRIMARY KEY,
    publication_id text NOT NULL UNIQUE
        REFERENCES sandbox_publications(publication_id) ON DELETE RESTRICT,
    channel text NOT NULL CHECK (channel = 'operations-dashboard-sandbox'),
    status text NOT NULL CHECK (status IN ('pending', 'delivered', 'failed')),
    created_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);

CREATE INDEX sandbox_delivery_outbox_status_idx
    ON sandbox_delivery_outbox (status, created_at);

-- migrate:down
DROP TABLE IF EXISTS sandbox_delivery_outbox;
DROP TABLE IF EXISTS sandbox_publications;
