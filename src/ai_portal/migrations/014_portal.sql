-- AP-PORTAL-006A-R2: per-event/operation retry budget isolation for handoff_attempts.
-- Additive nullable columns; legacy rows fall back to the handoff operation. No table rewrite.
-- Rollback: restore pre-upgrade backup or drop the added columns on a copy.

ALTER TABLE handoff_attempts ADD COLUMN event_id TEXT;
ALTER TABLE handoff_attempts ADD COLUMN operation TEXT;

CREATE INDEX IF NOT EXISTS idx_handoff_attempts_event ON handoff_attempts (event_id, operation, state);
