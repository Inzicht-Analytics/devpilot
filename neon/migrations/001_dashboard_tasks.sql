CREATE SCHEMA IF NOT EXISTS devpilot_private;

CREATE TABLE devpilot_private.tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id text NOT NULL CHECK (btrim(owner_id) <> ''),
    repository text NOT NULL CHECK (btrim(repository) <> ''),
    title text NOT NULL CHECK (btrim(title) <> ''),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN (
        'queued', 'planning', 'blocked', 'awaiting_approval',
        'completed', 'failed', 'cancelled'
    )),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (updated_at >= created_at)
);

CREATE INDEX tasks_owner_recent_idx
    ON devpilot_private.tasks (owner_id, updated_at DESC, id DESC);

REVOKE ALL ON SCHEMA devpilot_private FROM PUBLIC;
REVOKE ALL ON TABLE devpilot_private.tasks FROM PUBLIC;
