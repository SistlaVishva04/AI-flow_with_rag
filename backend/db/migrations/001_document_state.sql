-- Apply once to the existing PostgreSQL database with the old backend stopped.
-- Existing rows and inserts from older code remain quarantined.
BEGIN;
ALTER TABLE documents ADD COLUMN state VARCHAR NOT NULL DEFAULT 'legacy',
    ADD CONSTRAINT documents_state_check CHECK (state IN ('legacy', 'pending', 'ready', 'deleting'));
COMMIT;
