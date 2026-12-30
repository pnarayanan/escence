ALTER TABLE scans ADD COLUMN IF NOT EXISTS note TEXT;
ALTER TABLE scans ADD COLUMN IF NOT EXISTS provider TEXT;

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS last_error TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_jobs_claim
    ON jobs (status, run_after, lease_expires_at, created_at);

CREATE UNIQUE INDEX IF NOT EXISTS idx_scans_one_active_per_household
    ON scans (household_id)
    WHERE status IN ('AWAITING_UPLOAD', 'QUEUED', 'PROCESSING');

CREATE OR REPLACE FUNCTION claim_next_job(p_lease_seconds INTEGER)
RETURNS TABLE (
    scan_id UUID,
    household_id UUID,
    attempts INTEGER,
    lease_token UUID
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    WITH candidate AS (
        SELECT j.scan_id
        FROM jobs j
        WHERE (j.status = 'QUEUED' AND j.run_after <= now())
           OR (
               j.status = 'PROCESSING'
               AND j.lease_expires_at IS NOT NULL
               AND j.lease_expires_at < now()
           )
        ORDER BY j.run_after ASC, j.created_at ASC
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    UPDATE jobs j
    SET status = 'PROCESSING',
        attempts = j.attempts + 1,
        lease_token = gen_random_uuid(),
        lease_expires_at = now() + make_interval(secs => p_lease_seconds),
        updated_at = now()
    FROM candidate c
    WHERE j.scan_id = c.scan_id
    RETURNING j.scan_id, j.household_id, j.attempts, j.lease_token;
$$;

GRANT EXECUTE ON FUNCTION claim_next_job(INTEGER) TO escence_app;
