-- PostgreSQL migration for immutable regional candidate, evaluation and deployment journals.
BEGIN;
CREATE SCHEMA IF NOT EXISTS sdss_mlops;
REVOKE ALL ON SCHEMA sdss_mlops FROM PUBLIC;

CREATE TABLE IF NOT EXISTS sdss_mlops.candidate (
    institution text NOT NULL,
    environment text NOT NULL CHECK (environment IN ('development', 'staging', 'synthetic')),
    id text NOT NULL CHECK (id ~ '^c-[0-9a-f]{62}$'),
    model_id text NOT NULL,
    version text NOT NULL,
    scope text NOT NULL CHECK (scope ~ '^[0-9a-f]{64}$'),
    sensor text NOT NULL CHECK (sensor IN ('sentinel-2', 'landsat')),
    year integer NOT NULL CHECK (year BETWEEN 1984 AND 2100),
    banten integer NOT NULL CHECK (banten IN (0, 1)),
    west_java integer NOT NULL CHECK (west_java IN (0, 1)),
    manifest_sha256 text NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    manifest text NOT NULL CHECK (jsonb_typeof(manifest::jsonb) = 'object'),
    created_at text NOT NULL,
    PRIMARY KEY (institution, environment, id),
    UNIQUE (institution, environment, model_id, version),
    CHECK (banten + west_java >= 1),
    CHECK ((environment = 'synthetic') = (institution LIKE '%-synthetic')),
    CHECK ((manifest::jsonb->>'evidence_kind' = 'synthetic') = (environment = 'synthetic'))
);
CREATE TABLE IF NOT EXISTS sdss_mlops.candidate_event (
    institution text NOT NULL,
    environment text NOT NULL,
    candidate_id text NOT NULL,
    revision integer NOT NULL CHECK (revision >= 1),
    request_id text NOT NULL,
    request_digest text NOT NULL CHECK (request_digest ~ '^[0-9a-f]{64}$'),
    state text NOT NULL,
    event_data text NOT NULL CHECK (jsonb_typeof(event_data::jsonb) = 'object'),
    PRIMARY KEY (institution, environment, candidate_id, revision),
    UNIQUE (institution, environment, candidate_id, request_id),
    FOREIGN KEY (institution, environment, candidate_id)
        REFERENCES sdss_mlops.candidate(institution, environment, id)
);
CREATE TABLE IF NOT EXISTS sdss_mlops.deployment (
    institution text NOT NULL,
    environment text NOT NULL,
    slot text NOT NULL CHECK (slot ~ '^[0-9a-f]{64}$'),
    slot_revision integer NOT NULL CHECK (slot_revision >= 1),
    id text NOT NULL CHECK (id ~ '^d-[0-9a-f]{62}$'),
    candidate_id text NOT NULL,
    event_data text NOT NULL CHECK (jsonb_typeof(event_data::jsonb) = 'object'),
    PRIMARY KEY (institution, environment, slot, slot_revision),
    UNIQUE (institution, environment, id),
    FOREIGN KEY (institution, environment, candidate_id)
        REFERENCES sdss_mlops.candidate(institution, environment, id)
);
CREATE INDEX IF NOT EXISTS mlops_candidate_filters ON sdss_mlops.candidate
    (institution, environment, sensor, year, created_at DESC);
DO $policies$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['candidate', 'candidate_event', 'deployment'] LOOP
        EXECUTE format('ALTER TABLE sdss_mlops.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE sdss_mlops.%I FORCE ROW LEVEL SECURITY', table_name);
        IF NOT EXISTS (SELECT FROM pg_policies WHERE schemaname = 'sdss_mlops'
                       AND tablename = table_name AND policyname = 'institution_scope') THEN
            EXECUTE format(
                'CREATE POLICY institution_scope ON sdss_mlops.%I
                 USING (institution = current_setting(''sdss_storage.institution'', true))
                 WITH CHECK (institution = current_setting(''sdss_storage.institution'', true))',
                table_name);
        END IF;
    END LOOP;
END;
$policies$;
GRANT USAGE ON SCHEMA sdss_mlops TO sdss_storage_app;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA sdss_mlops TO sdss_storage_app;
COMMIT;
