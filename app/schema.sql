CREATE TABLE IF NOT EXISTS rooms (
 id uuid PRIMARY KEY, premise text NOT NULL, version integer NOT NULL DEFAULT 0,
 scenes jsonb NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS turns (
 id uuid PRIMARY KEY, room uuid NOT NULL REFERENCES rooms, base integer NOT NULL,
 author text NOT NULL, attempt integer NOT NULL DEFAULT 0, status text NOT NULL DEFAULT 'pending',
 created timestamptz NOT NULL DEFAULT now(), finished timestamptz
);
CREATE TABLE IF NOT EXISTS jobs (
 id bigserial PRIMARY KEY, turn_id uuid NOT NULL REFERENCES turns,
 role text NOT NULL, phase text NOT NULL, attempt integer NOT NULL,
 payload jsonb NOT NULL, result jsonb, lease uuid, expires timestamptz, tries integer NOT NULL DEFAULT 0,
 UNIQUE(turn_id,role,phase,attempt)
);
CREATE TABLE IF NOT EXISTS events (
 room uuid NOT NULL REFERENCES rooms, version integer NOT NULL, scene text NOT NULL,
 turn_id uuid NOT NULL UNIQUE REFERENCES turns, PRIMARY KEY(room,version)
);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(role,id) WHERE result IS NULL;
ALTER TABLE rooms ADD COLUMN IF NOT EXISTS facts jsonb NOT NULL DEFAULT '[]';
