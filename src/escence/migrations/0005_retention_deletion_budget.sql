ALTER TABLE scans ADD COLUMN IF NOT EXISTS video_deleted_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_scans_video_retention
    ON scans (created_at)
    WHERE video_path IS NOT NULL AND video_deleted_at IS NULL;

CREATE OR REPLACE FUNCTION list_expired_scan_videos(
    p_cutoff TIMESTAMPTZ,
    p_limit INTEGER DEFAULT 100
)
RETURNS TABLE (
    scan_id UUID,
    household_id UUID,
    video_path TEXT
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT s.id, s.household_id, s.video_path
    FROM scans s
    WHERE s.video_path IS NOT NULL
      AND s.video_deleted_at IS NULL
      AND s.status NOT IN ('AWAITING_UPLOAD', 'QUEUED', 'PROCESSING')
      AND s.created_at < p_cutoff
    ORDER BY s.created_at ASC, s.id ASC
    LIMIT GREATEST(p_limit, 0);
$$;

GRANT EXECUTE ON FUNCTION list_expired_scan_videos(TIMESTAMPTZ, INTEGER) TO escence_app;

CREATE OR REPLACE FUNCTION global_scan_usage_today()
RETURNS TABLE (
    scan_count BIGINT,
    estimated_spend_usd DOUBLE PRECISION
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    WITH day_start AS (
        SELECT date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS ts
    )
    SELECT
        (
            SELECT count(*)::BIGINT
            FROM scans s, day_start d
            WHERE s.created_at >= d.ts
        ),
        (
            SELECT COALESCE(sum(u.estimated_cost_usd), 0)::DOUBLE PRECISION
            FROM usage_log u, day_start d
            WHERE u.created_at >= d.ts
        );
$$;

GRANT EXECUTE ON FUNCTION global_scan_usage_today() TO escence_app;
